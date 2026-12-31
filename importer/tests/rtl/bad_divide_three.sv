// division is only supported
module bad_divide_three (input logic [7:0] a, output logic [7:0] q);
    assign q = a % 3;
endmodule
